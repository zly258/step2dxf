# Real public STEP engineering-drawing validation

The inventory contains **90 records and 89 distinct original STEP SHA256 hashes** (declared millimetre file units; two earlier FESTO records shared one hash, now correctly counted). Four newly tested sources completed actual conversion; other records retain historical measurements or attempts, not full reruns. Models/DXFs are not redistributed. [Sources and hashes](validation_sources.json) · [Source-identity/cache measurements](validation_source_cache.json) · [Native assembly audits](validation_native_assembly.json) · [Historical measurements](validation_results.json).

## Source identity, batch-cache correctness and drawing safety

**Reproduced a wrong-model risk:** the previous model and HLR caches used only filename, byte size and modification time. Two authentic public metric reference models, a KFL08 bearing housing (35 solids, 12.6×48×27 mm) and a 50 mm fan (2 solids, 50×50×11 mm), were copied to separate paths named `shared.step`; trailing whitespace equalized the smaller fan to 1,187,725 bytes and both had the same mtime. Independent native reads of the originals and collision copies agreed exactly on solid/face counts, overall and occurrence envelopes. No geometry was changed. Converting the fan immediately after the bearing returned success and a cache hit but drew the 35-solid bearing again. Zero DXF structural audit errors and 9/9 consistent internal linear definition points did **not** validate the fan.

| In-process, actual CLI fan conversion | Prior build | Final candidate |
|---|---:|---:|
| HLR cache hit | Yes (wrong) | No (correct recalculation) |
| Source/output BOM solids | 2/35 | 2/2 |
| Reported XYZ spans (mm) | 12.6×48×27 | 50×50×11 |
| Actual visible drawing entities | 2,171 | 4,326 |
| Native linear definition points and displayed values | 9/9 (wrong source) | 3/3 (correct source) |
| Maximum actual orthographic span error (mm) | **37.4** | **0.0000002** |
| Independent DXF structural errors/fixes | 0/0 | 0/0 |

![Real cache collision: original fan and incorrect/correct DXFs](images/public-validation/source_cache_collision.jpg)

**Repair:** stream the complete source SHA256 alongside filename, size and mtime; reject a change detected while fingerprinting/importing. HLR v26 includes native backend, full-precision geometry parameters, occurrence ID, visible-line cleaning and centerline overshoot; unidentified in-memory shapes do not share projections. Old cache entries are invalidated. Model cache entries distinguish drawing number/name, material and density. Copies in different directories with identical content, name and mtime still reuse native geometry and HLR, with the current path rebound and editable BOM rows copied. Previously displayed GUI geometry must match the input source snapshot. Same-length revisions refresh managed source copies; old unmarked directories compare content before reuse. Explicit template titles remain user-editable; the collision test reused the repository configuration's example GB-302 title, not a source-certified fan/bearing part number.

**Measured cold/warm cache** (full observed CLI and preview time under shared-machine load, not isolated performance): bearing prior cold/warm/cross-directory 10.34/7.27/5.82 s, candidate 8.51/7.33/6.08 s. The identical copy still hit HLR. The incorrect prior fan's 6.08 s is not a performance gain; correct recomputation took 10.55 s. Clearing process model/HLR memory but retaining disk cache then reloading the bearing also drew the correct bearing. No overall speedup claim.

| Original metric reference | Solids/faces | Actual BOM IDs | Actual source-edge anchors | Native linear dimensions | Maximum actual orthographic span difference (mm) |
|---|---:|---:|---:|---:|---:|
| [KFL08 bearing housing](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Mountings/KFL08/KFL08.step) | 35/324 | 35/35 | 5/5 | 9/9 | **0.0410615** (left view 48→47.959) |
| [50×50 mm fan](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/fans/fan-50x50mm.step) | 2/93 | 2/2 | 2/2 | 3/3 | 0.0000002 |
| [Architectural sliding louvered window](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Windows/Sliding/Sliding_window.step) | 56/368 | 56/56 | 30/30 | 16/16 | 0.0000002 |
| [MK8 extruder](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Hotend/MK8.step) | 16/665 | 16/16 | 11/11 | 19/19 | 0.0000001 |

All 109 original occurrence IDs matched the actual BOM rows, 47/47 native linear definition points and displayed values agreed, and 48/48 generated balloons had the proven source-visible anchors. Another 61 source solids did not receive balloons; labeling is not complete. Four original BReps were valid and all four native DXFs independently reopened with zero structural audit errors/fixes; no tested balloon text overlaps, proper straight-leader crossings or view/table-region conflicts were found. **The bearing left view retains 0.0411 mm residual, exceeding the strict 0.01 mm diagnostic target and requiring further HLR review.** The other three sources were within 2.1e-7 mm. Window and MK8 actual CLI times: 11.869 and 10.536 s. Template material, weight and technical fields are assumptions; procurement/manufacturing dimensions, GD&T, non-linear annotation completeness and Windows CAD were not certified.

![Real window and MK8: independent original STEP rendering and actual DXF](images/public-validation/source_cache_additional_models.jpg)

Original FreeCAD Library assets (fixed revision 398e284): [CC BY 3.0](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/LICENSE-Assets). Contributor history: KFL08 hasecilu (b7b292a); fan Obijuan (5a1ef87) and WladIMirG (6f071a4); window Francisco-Rosa (56660e8) and WladIMirG (6f071a4; path migration history); MK8 Daniel Stauffer (48b1f44, d1f1cf4) and WladIMirG (6f071a4). Source renders use independent native tessellation; drawings are actual CLI previews of saved DXFs, not mockups. [Source identity and per-occurrence/dimension evidence](validation_source_cache.json).

**Packaging safety:** default wrappers preserve existing workspaces/exports; cleanup requires explicit `--clean-outputs` or PowerShell `-CleanOutputs`. Slim EXE archives continue to exclude loose docs, DXFs and project source. Help opens the language-specific online manual if no local manual exists; source packages retain offline manuals. The temporary actual slim ZIP was tested for these exclusions. No Windows EXE build or release published.

**Final regression:** all 210 tests passed (133.12 s; one third-party pytest deprecation warning), including the original cold/warm wall-clock comparison and both former packaging failures. The 7 isolated targeted tests also passed (5.30 s). No performance or quality threshold was weakened. Prior shared-machine timing variability and the interruption are recorded in the measurement JSON. The prior 93 MB CNC whole-machine timeout remains disclosed below. These are not the Fan Ning 350 examples; those models were not obtained or tested.

Reproduce on OCP 8.0.1.2: download both original sources above and run `python scripts/validate_source_cache.py bearing.step fan.step --repo <checkout> --out-dir <new-empty-dir>` (same script pointed at the old checkout for comparison). Normal `main.py convert ...` and `scripts/validate_native_occurrence_dxf.py` support independent verification.

## Native occurrence identity, visible edges and route quality

Four newly tested actual public engineering references completed native production CLI conversion and independent BRep/DXF read-back, with zero structural audit errors or fixes and valid transferred source BReps. A fifth complete 93 MB CNC machine timed out during bounded conversion.

- **Actual wrong BOM IDs:** the original VFD-CU had 108 balloons but only 94 table rows; 89 row IDs disagreed with the original code suffix (e.g. row 6 denoted source occurrence 16). All 108 original rows now agree. Native XCAF product labels and paths require identical topology and exact world location, not STEP record order. Body/COMPOUND/numeric source labels do not certify purchase identifiers, material or purchasing quantities. Maintain geometric occurrences rather than guessing identical parts via names and rounded mass. Text fits the actual BOM column.
- **Unrelated enclosure callouts:** projected bounding-box centers no longer snap hidden parts onto unrelated external edges. A native ISO HLR per-solid visible edge must be confirmed on the global drawing. VFD has 20 verified visible callouts; all actual arrow tips agree and the remaining 88 IDs are disclosed as unannotated, requiring individual/subassembly sheets. All original 108 BOM rows remain.
- **Actual line routing:** VFD proper main leader crossings 288→0, balloon text-box overlaps 1→0, center lines 584→28 while retaining visible-circle crosses, all 8,269 visible entities and 17 native linear dimensions. MIT E Vent crossings 90→5 retaining 50/50 proven callouts; FAULHABER 1→0. Swap existing legal label slots only if total proper crossings decrease and both labels clear geometry, other labels and sheet zones. No source tip/manual annotation moves and no label deletion. Residual crossings are disclosed; not a full drawing certification.
- **Volume reuse:** exact same topology, orientation and linear transform under translation only. On VFD 108 solids direct/cached/cached/direct volume-stage times 3.596/2.865/2.949/3.581 s, maximum direct per-solid difference 2.27e-13 mm³. Whole actual CLI 82.2→87.1 s, observed peak RSS 902→865 MiB. Concurrent cloud observations, not an overall speedup claim.

| Actual original model | Native solids/faces | Original BOM IDs | Verified/actual tips | Native linear dimensions | Proper arm crossings | Max orthographic readback span delta (mm) | CLI s |
|---|---:|---:|---:|---:|---:|---:|---:|
| [Mekanika VFD-CU CNC enclosure](https://raw.githubusercontent.com/mekanika-dev/pro/65e3aa750affb46adc6fd2fd03f39ca109febf83/cad/VFD-CU%20V1.2.stp) | 108/6199 | 108/108 | 20/20 | 17/17 | 0 | 0.0019003 | 87.1 |
| [MIT E Vent T-Slot mechanical reference](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Medical%20Parts/01%20Biomedical/MIT%20E%20Vent/MIT%20E%20Vent%20T-Slot.STEP) | 138/6067 | 138/138 | 50/50 | 25/25 | 5 | 0.000102225 | 104.2 |
| [FESTO 5/2 pneumatic valve reference](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electro-pneumatic/Manifolds/FESTO/VALVULA%205-2%20VIAS%20PNEUMATICA%20SIMPLES%20SOLENOIDE.STEP) | 38/1995 | 38/38 | 25/25 | 20/20 | 0 | 2e-07 | 36.1 |
| [FAULHABER 2342L precision motor reference](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/DC%20motor/FAULHABER%202342L-012CPR/FAULHABER_2342L-012CPR.step) | 51/3079 | 51/51 | 23/23 | 13/13 | 0 | 0.00258201 | 35.1 |

Across these four models: 335/335 original geometric item IDs, 118/118 actual balloon tips verified on native occurrence-specific visible edges, 75/75 native linear dimensions independently match definition points and displayed rounding. Actual saved-DXF orthographic spans differ from independent source BRep by at most 0.00258201 mm; maximum ordered native occurrence envelope difference 2.84e-14 mm. No detected view-envelope/table-zone intersections or overlapping balloon text boxes. This is not a manufacturing tolerance, complete original translation guarantee, full feature dimension coverage, or Windows CAD real-machine test. The MIT E Vent source declares millimetres and no unit conversion was applied, but 304.8 mm width may be inch-nominal stock; this is a supplemental mechanical geometry reference, not certified metric design or medical-device approval.

![Actual mechanical reference assembly and final exported DXF](images/public-validation/native_assembly_e_vent.jpg)

Original STEP independently BRep-rendered alongside the actual production CLI DXF preview. FreeCAD Library asset CC BY 3.0, contributor berserkdesign (e84063ab), [source](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Medical%20Parts/01%20Biomedical/MIT%20E%20Vent/MIT%20E%20Vent%20T-Slot.STEP) and [asset license](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/LICENSE-Assets). Source geometry not modified. Mekanika's README states a project license of CERN-OHL-S-2.0; the REUSE file pattern cad/*.step does not explicitly cover the .stp extension used here, so only source, hashes and numerical diagnostics are published, not its original models, DXF or geometry images.

**Large-machine limit:** actual complete Mekanika EVO-S CNC STEP, 93,245,710 bytes, SHA256 487cda0faecbc04dd1d2b4bbe2db2feea9cbfbbff634dc138980d615e472e, timed out at 100.1 s with observed peak RSS 821 MiB. No DXF: failure, not counted as passing. No evidence a longer run will complete. Large-machine decomposition and resource budgeting remain necessary.

Reproduction, OCP 8.0.1.2: copy config/drawing_config.json to validation_config.json and set dxf_export_mode=NATIVE_R2010, use_project_workspace=false, enable_hlr_cache=false, auto_recommend_paper=true, enable_tech_reqs=false. Run:

    python main.py convert source.step --config validation_config.json --mode assembly_only --no-cache --json --json-out result/out.json -o result/out.dxf --preview result/out.png
    python scripts/validate_native_occurrence_dxf.py source.step result

The final complete suite had 204/207 passing, 3 failures (110.67 s). The elapsed-time comparison passed in isolated rerun; the other two failures are historical packaging tests. The final additional route regression and isolated timing/focused tests passed 6/6. No thresholds or packaging policy changed.

[Full independent native BRep/DXF item, dimension and anchor records](validation_native_assembly.json) · [Original source, license and hash manifest](validation_sources.json)

## Native geometry gate, BOM envelopes and paginated detail export

### A text bridge is not native engineering CAD

On the same SHA256-verified 355-solid pedal pump, the preceding application silently fell back to the text bridge under incompatible OCP 7.8.1.1 and reported only 65 occurrences; the real digital caliper has 30 native solids, versus 21 reported by the old bridge, with substantial projection errors. The current candidate under that old runtime returns JSON `unsupported_native_backend_version`, exit 2, **no DXF**. External STEP with an unavailable or failed native import also explicitly errors. The special bridge for marked internal generated samples remains. Actual supported runtime: OCP 8.0.1.2. JSON identifies the backend, source topology validity and review status. A native invalid BRep is reference-only, distinct from runtime/transfer failure. A valid transferred BRep is not proof of complete source transfer or manufacturing authorization; a public source STEP emitted unresolved-reference warnings, and original design data still requires review.

![Actual legacy bridge vs native digital caliper](images/public-validation/detail_native_backend_caliper.jpg)

### Native occurrence envelopes instead of inflated fast bounds

Every assembly occurrence uses native OCCT `AddOptimal` at 0.001 mm display precision, without forcing a 1 mm minimum. On the real 355-solid pump, old/new displayed extent differences exceed 0.1 mm on 96 occurrences and 1 mm on 19, maximum 4.9 mm. Original item 55 changes from 6.7×37.9×37.9 to 3×35×35 mm, consistent with its independent detail. Item 73 changes 22.9×22.9 to 22×22 mm. These are **world-axis bounding extents**, not stock cut dimensions, physical wall thickness or local dimensions. Trimmed freeform envelopes may remain conservative. Existing bounded support-plane refinement remains available when generating actual individual details; no expensive freeform extrema loop on every BOM row.

The same native 355-solid source in an isolated bounds-stage A/B/B/A test: old `Add_s` median 0.038 s, uncached `AddOptimal` 8.080 s, a roughly eight-second accuracy cost, not an overall speedup. Cache reuse requires a strongly retained native TShape, exact linear transform/orientation and IsPartner; only translation changes the coordinates. Independent cached-versus-uncached comparison across all 355 solids and eight new sources gives maximum coordinate difference 1e-7 mm (pump 5.7e-14), with every three-decimal BOM extent identical. Shared-cloud A/B/B/A timings 9.46/8.32/7.60/8.26 s are observations, not a general speed claim.

### Selected original occurrence detail batches

```bash
python main.py convert pump.step --mode assembly_only --json --json-out overview.json -o pump.dxf
python main.py convert pump.step --part-seqs 38,39,55,73 --detail-limit 20 --out-dir selected_details --export-png --json
python main.py convert pump.step --missing-from overview.json --detail-limit 20 --detail-offset 0 --out-dir missing_details --export-png
```

- Comma lists and inclusive ascending ranges select original IDs without guessing geometry. Default page size 20, maximum 100; continue the same selection with the manifest's `next_offset`.
- Missing-item selection validates actual source SHA256, native backend/ordered-envelope fingerprint and the complete original BOM partition. Stale or legacy overview JSON, a different source or BOM override is rejected. One source load per batch; each occurrence is isolated. Missing IDs are recorded and processing continues, partial failure exits nonzero. Existing drawings/manifests are not overwritten; only explicitly requested artifacts are exported, without implicit workspace copies.
- The actual 355-solid pump overview retains 22 callouts and 333 unannotated IDs. Explicit 38/39/55/73 produced four details and 999 failed explicitly. Missing-ID pages 1 (3,4) and 2 (5,6) produced four details; `next_offset` 2→4, 329 still outstanding. No full assembly-detail coverage claim. A separate 30-solid caliper produced details 1/4/10.
- **11 detail DXFs, zero structural audit errors; all 11 native source occurrences valid; 51/51 native linear dimension endpoint and displayed rounding checks pass.** Caliper item 1 has one origin-label / 9.5 dimension text overlap; the other details have no detected label-envelope collision in this check. Engineering review remains necessary. Each original ID, independent source spans and detailed read-back metrics are in the validation data.

![Actual missing-item detail pages](images/public-validation/detail_pump_missing_pages.jpg)

![Actual selected caliper occurrence details](images/public-validation/detail_caliper_selected.jpg)

### Eight additional actual public sources

With the same supported OCP 8.0.1.2, both unmodified baseline and final candidate actually generated DXF for 8/8 cases; all eight source BReps valid and all orthographic-span diagnostics pass, **107/107** native linear definition-point and display-rounding checks agree, independent ezdxf audits zero errors/fixes, zero label-envelope overlap / outline contacts in this check. Metric source declaration is not a claim of complete manufacturing semantics or dimension coverage. Diagnostic threshold unchanged: max(0.0002, min(0.05, 0.1% source span)) mm, not a manufacturing tolerance. NIST archive drawing-specific reuse rights unconfirmed: metrics and link only. Actual CLI times are finite concurrent observations, not isolated performance benchmarks.

| Original model | Solids/faces | Verified linear dimensions | Callout coverage | Maximum orthographic span difference (mm) | CLI A/B seconds |
|---|---:|---:|---:|---:|---:|
| [Anti-backlash nut assembly](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Mountings/T8_screw_nut/Anti_backlash_nut/T8_antibacklash_nut.step) | 3/136 | 3/3 | 3/3 | 2e-07 | 60.8/47.1 |
| [Digital caliper](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Industrial%20Design/Hand%20tools/Measuring%20tools/Digital_caliper/Digital_caliper.step) | 30/1847 | 15/15 | 30/30 | 1e-07 | 37.6/30.2 |
| [DHB12 motor driver](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motor%20Drivers/DHB12/DHB12.stp) | 42/289 | 14/14 | 42/42 | 2.13e-14 | 24.7/21.1 |
| [Structural glazing assembly](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Windows/Glass-skin/Structural%20glazing.step) | 31/262 | 14/14 | 31/31 | 4.55e-13 | 19.2/14.4 |
| [Drawer cabinet](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Industrial%20Design/Storage/GenericDrawers_1000x600x900mm.step) | 1/57 | 18/18 | — | 2.27e-13 | 19.9/10.7 |
| [Steel connector SAE380](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Industrial%20Design/Connectors/Ironsmith%20Parts/SAE380_80_2.step) | 1/66 | 24/24 | — | 1.86e-11 | 14.2/8.6 |
| [Double shutter-door assembly](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Doors/Shutter/Double%20doors%20with%20shutters%20and%20trim.step) | 100/1260 | 15/15 | 100/100 | 2e-07 | 42.3/38.3 |
| [Spectrometer rear plate (NIST archive)](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/CMU/spectrometer/rear_plate_36.hh.sat.stp) | 1/80 | 4/4 | — | 8.88e-16 | 9.9/8.6 |

![100-solid shutter door and 31-solid glazing actual drawings](images/public-validation/detail_building_actual.jpg)

Public images show corresponding previews of actually generated CLI DXFs, independently read back. FreeCAD Library assets CC BY 3.0: caliper contributor hasecilu; architectural contributor WladIMirG (path revision yorikvanhavre). Teog pump CERN-OHL-S-2.0 (source LICENSE); exact source and credits in the manifest. Original assets are not redistributed. Template material, weight, technical requirements and roughness remain editable assumptions, not source certification.

Final full regression 202 tests: **200 passed, two historical packaging failures** (manual EXE staging; obsolete clean_workspaces argument), unchanged release policy. Corrected the unrelated startup state-path test's checkout-name assumption to validate the supplied path contract. Added native backend rejection, SHA/ordered identity, pagination and isolated failure/no-overwrite tests, plus shared native topology envelope regression.

## Historical geometry quality and selected-part details (13 models)

New FreeCAD Library and NIST VDS/STI engineering archive sources cover structural sheet, HVAC, connectors, electrical mounts, equipment, assemblies and mechanical components. NIST archive models are reference design data, not claims of operational plants or certified machinery. Third-party rights on those archival source designs have not been individually established, so only measurements and links are published, not their geometry images. Files declare mm; no conversion from inch-based source files was performed, and nominal design intent is not assumed.

| Same-source actual diagnostics (13 new sources) | Before | Final candidate |
|---|---:|---:|
| Actual DXF produced within 180 seconds | 13/13 | 13/13 |
| DXF structural audit errors | 0 | 0 |
| Three orthographic extent checks passed | 12/13 | 13/13 |
| Native linear endpoints and display rounding verified | 147/149 | 148/148 |
| Text overlap, outline, frame escape and table/frame clashes | 0 | 0 |
| Combined diagnostic incl. source BRep validity and BOM coverage | 11/13 | **12/13** |

Maximum actual new-cohort span difference is **0.009815 mm**. The NIST VDS compressor's source BRep is invalid (255 faces): its output passed projection, structure and 23 native dimension checks but remains reference-only. These diagnostics do not certify manufacturing, every feature dimension, or GD&T.

### Three observed corrections

1. **Trimmed BRep supports, not loose spline bounds:** the earlier 7.073 mm square-round transition X discrepancy was not confirmed missing silhouette geometry. OCCT AddOptimal returned X=-6.896625…300.177369 mm. Independent original-BRep distance to six outside support planes gave X=-0.000000268…300.000632 mm, corroborated by 189,474 nodes of a 0.005 mm mesh. Real baseline and candidate DXFs both span about 300 mm with maximum actual three-view discrepancy 0.007392 mm. Baseline incorrectly reported 307.074 in its model metadata; candidate reports 300.001. Only valid freeform BReps with at most 80 faces receive six bounded support queries; all witness coordinates and distances must agree, otherwise retain conservative bounds. The four source solids, 46 faces and 17 native linear dimensions are preserved; no missing outline is fabricated.
2. **Fine genuine curved silhouette edges:** a fixed 0.1 mm segment filter discarded real visible extremal edges on the 720-face lead screw. Exact-mode orthographic freeform Poly HLR uses the shortest source extent to preserve short segments for aspect ratios ≥20, without increasing mesh refinement. Actual maximum span discrepancy 0.152531→0.000231 mm, versus independent source supports of 8.1097277×8.1097308×251.25 mm. Native linear dimensions 4→3 (8.1, 251.2, 8.1), so one detail dimension is no longer generated; thread semantics remain unverified. Actual CLI times 112.3→120.6 s under different concurrent loads, not a speedup claim.
3. **No accidental wide-sheet break:** a real 840×2000×25 mm roof sheet was wrongly shortened along its 840 mm width to 662 mm; two native definition-point spans disagreed with their labels by 178 mm. The corrected break criterion checks all three source dimensions; actual orthographic extents agree to about 1e-12 mm, and all 8 native linear endpoints and display labels verify. ISO depiction returns to full shape. Actual long-beam/column break regressions still pass; JSON now discloses intentionally broken views, whose shortened endpoints must not be used as full source-space measures.

### One exact original BOM occurrence at a time

Use `inspect` or the overview JSON's `bom_annotation_coverage.unannotated_item_ids`, then:

```bash
python main.py convert pump.step --part-seq 38 -o pump_38.dxf --preview pump_38.png --json
```

The selection is one original occurrence, not a guessed part name or the entire assembly; nonpositive/unknown IDs, directory batches and custom BOM overrides are rejected. Four omitted original occurrences from the actual 355-solid pedal pump (only 22 overview callouts) were converted:

| Original seq | Source solids/faces | Actual source XYZ spans (mm) | Native linear | Combined diagnostic |
|---|---:|---|---:|---|
| 38 | 1/21 | 55×49.870799×55 | 11/11 | Pass |
| 39 | 1/5 | 48×18.232980×48 | 6/6 | Pass |
| 55 | 1/199 | 35×35×3 | 3/3 | Pass |
| 73 | 1/12 | 22×22×6 | 3/3 | Pass |

Four actual sheets independently re-read as the selected valid original solid, 23/23 native linear dimensions and layout checks passed. Original overview BOM indexing envelope for #55 was 37.9×37.9×6.7 mm, while the actual source detail is 35×35×3 mm. **Detail bounds and title now use source geometry, but all overview BOM fast-envelope dimensions have not been corrected.** Four examples are not coverage of all 333 omitted IDs or automatic subassembly grouping. Template material, weight, technical requirements and finish are editable assumptions, not source certification.

### Actual output images

Real original BRep rendering or actual CLI before/after previews, paired with independent DXF readback. Credits and source licenses are recorded in the [source manifest](validation_sources.json).

| Evidence | Actual result |
|---|---|
| Square-round transition: source and drawing | [![Square-round transition: source and drawing](images/public-validation/quality_square_round_duct.jpg)](images/public-validation/quality_square_round_duct.jpg) |
| Lead screw actual before/after | [![Lead screw actual before/after](images/public-validation/quality_threaded_lead_screw_comparison.jpg)](images/public-validation/quality_threaded_lead_screw_comparison.jpg) |
| Roof sheet break correction | [![Roof sheet break correction](images/public-validation/quality_roof_steel_sheets_comparison.jpg)](images/public-validation/quality_roof_steel_sheets_comparison.jpg) |
| Real multi-solid duct | [![Real multi-solid duct](images/public-validation/quality_extended_duct_bend.jpg)](images/public-validation/quality_extended_duct_bend.jpg) |
| Column connector | [![Column connector](images/public-validation/quality_ppa_column_connector.jpg)](images/public-validation/quality_ppa_column_connector.jpg) |
| Four selected original pump occurrence sheets | [![Four selected original pump occurrence sheets](images/public-validation/quality_pump_selected_details.jpg)](images/public-validation/quality_pump_selected_details.jpg) |

### Thirteen new actual cases

CLI measured wall times are concurrent observations, not an isolated performance benchmark. The established extent diagnostic threshold remains max(0.0002, min(0.05, 0.001×source span)) mm, not manufacturing tolerance.

| Model / source | Solids/faces | Native linear | Max span delta (mm) | Combined diagnostic | CLI s |
|---|---:|---:|---:|---|---:|
| [Extended rectangular duct bend](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/HVAC/Ducts/Rectangular/Conections/Extended_retangular_bend.step) | 4/76 | 10/10 | 4.45262e-05 | Pass | 8.4 |
| [Folding table assembly](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Industrial%20Design/Tables/Wooden%20Folding%20Table.step) | 14/116 | 15/15 | 3.40797e-05 | Pass | 8.5 |
| [EN60715 DIN rail](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Mountings/DIN%20rail%20EN60715/din_rail.step) | 1/30 | 6/6 | 0 | Pass | 9.2 |
| [Laundry equipment](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Industrial%20Design/Appliances/LaundryMachine_600mm.step) | 1/31 | 18/18 | 0 | Pass | 9.5 |
| [Column connector](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Industrial%20Design/Connectors/Ironsmith%20Parts/PPA100.step) | 1/32 | 10/10 | 2.84217e-14 | Pass | 9.5 |
| [Profiled steel roof sheet](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Roof/steel-sheets-2000mm.step) | 1/62 | 8/8 | 9.98313e-13 | Pass | 11.3 |
| [STI valve reference](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/STEP/STI/valve/valve.stp) | 1/44 | 4/4 | 3.55271e-15 | Pass | 11.8 |
| [VDS chamber](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/VDS/chamber/chamber.stp) | 1/50 | 18/18 | 0.00981477 | Pass | 19.3 |
| [VDS cabinet reference](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/VDS/compcab/compcab.stp) | 1/170 | 11/11 | 3.41061e-13 | Pass | 14.8 |
| [VDS compressor reference](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/VDS/compressor/compressor.stp) | 1/255 | 23/23 | 0.000207293 | Invalid source BRep | 24.9 |
| [VDS impeller](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/VDS/impeller/impeller.stp) | 1/89 | 7/7 | 3.43273e-05 | Pass | 10.5 |
| [VDS impeller housing](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/VDS/impeller_housing/impeller_housing.stp) | 1/8 | 6/6 | 4.56801e-05 | Pass | 6.8 |
| [VDS motor flange](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/VDS/motor_flange/motor_flange.stp) | 1/17 | 12/12 | 4.71498e-05 | Pass | 7.4 |

### Regression

Final code full suite: **195 passed, 2 failed** out of 197 (166.68 s). Both failures are the existing release-packaging tests: EXE user-manual staging and the `clean_temp_artifacts` signature. Four new targeted regressions and existing genuine slender beam/column break tests pass; packaging scripts are unchanged. The earlier GNSS and mini vacuum pump controls were also rechecked and passed the combined diagnostic.

## Earlier cross-industry dataset: 23 models

Nine application families cover building components, HVAC, industrial piping, mechanical transmission, electrical/electronics, instrumentation, manufacturing equipment, agricultural water systems and mechanical assemblies. The largest building model spans 7,498 mm (35 solids); the water-pump assembly has 355 solids and 4,963 BRep faces; the chassis has 47 solids and 1,296 faces. These are real public CAD sources, not dummy primitives or repeated size variants.

| Actual diagnostic | Before | Final candidate |
|---|---:|---:|
| Native DXFs produced within 180 s | 23/23 | 23/23 |
| ezdxf structural audit errors | 0 | 0 |
| Orthographic extent passes | 22/23 | 23/23 |
| Annotation text / visible outline collisions | 4 | 0 |
| Overlapping annotation text pairs | 2,809 | 0 |
| Text, outline and sheet-frame checks all clear | 15/23 | 23/23 |
| Combined valid source BRep, extent/layout/native-size checks and full BOM callout coverage | 14/23 | **20/23** |

All **273/273 native linear dimensions** match planned definition endpoints and displayed rounding when independently remeasured; maximum recording difference 2.27×10⁻¹³ mm. No identical same-layer VISIBLE/HIDDEN/CENTER lines or invalid DXF structures were detected. Maximum orthographic extent difference is 0.03030 mm. Eighteen drawings contain hidden-layer entities; hiding hidden lines on dense assemblies is the default, not evidence of full manufacturing-view accuracy. Text/outline tests do not certify every leader crossing, feature dimension, tolerance or GD&T requirement.

### Fixes driven by observed failures

- Preserve the planner's explicit small dimension-label shifts at native DXF export and reserve the real MTEXT font envelope rather than compatibility TEXT estimates. Text clashes in the geared motor, RJ45, scaffolder and other drawings and text/outline collisions in the facade and mechanical assemblies were removed.
- In requested EXACT mode, compact bounded-complexity Poly HLR uses the source's shortest nonzero extent to constrain mesh precision. The GNSS antenna top-view discrepancy dropped from 0.0713/0.0357 mm to 0/0 mm. Its three overall dimensions (44, 44, 40.8 mm) remain; five prior detail dimensions are no longer automatically generated and should be reviewed manually. Complex lead screws are not subjected to unbounded refinement.
- **Assembly callout capacity:** The source pedal-driven pump's 355 item callouts and 24 native linear dimensions yielded 2,803 overlapping text pairs plus one outline collision. The partial overview activates only for extreme overload beyond three full perimeter rows; moderate assemblies retain their labels for final global avoidance. The final overview reserves 22 large-part item callouts according to available perimeter and spacing, with all 24 linear dimensions and all 355 actual DXF BOM row identifiers retained. No text overlaps or outline collisions remain. The drawing summary explicitly states partial 22/355 coverage, and JSON lists 333 unannotated IDs; this overview requires separate subassembly/detail drawings and is not counted as fully passing. Baseline 161.5 s versus candidate 162.0 s under the same 180-second cap; final severe-overload retest 92.6 s with identical callout coverage, dimension records and view positions, independently read back with no clashes. These are observed times under different concurrent loads, not a controlled speed benchmark.

### Real source and drawing comparisons

Left is a depth-buffered independent original STEP BRep rendering; right is the actual final CLI drawing preview, associated with a separately reopened native DXF. No fabricated illustrative model. Source file credits and licenses are in the manifest.

| Case | Original and actual drawing |
|---|---|
| Six-module glazing facade | [![Six-module glazing facade](images/public-validation/industry_glazing_facade.jpg)](images/public-validation/industry_glazing_facade.jpg) |
| DN15 FIG130 fitting | [![DN15 FIG130 fitting](images/public-validation/industry_dn15_fig130.jpg)](images/public-validation/industry_dn15_fig130.jpg) |
| ISO 606 sprocket | [![ISO 606 sprocket](images/public-validation/industry_sprocket_18.jpg)](images/public-validation/industry_sprocket_18.jpg) |
| CQRobot geared motor | [![CQRobot geared motor](images/public-validation/industry_cqrobot_gear_motor.jpg)](images/public-validation/industry_cqrobot_gear_motor.jpg) |
| Schneider mini circuit breaker | [![Schneider mini circuit breaker](images/public-validation/industry_schneider_mcb.jpg)](images/public-validation/industry_schneider_mcb.jpg) |
| STA-901A GNSS antenna | [![STA-901A GNSS antenna](images/public-validation/industry_gnss_antenna.jpg)](images/public-validation/industry_gnss_antenna.jpg) |
| 3D printer hotend | [![3D printer hotend](images/public-validation/industry_printer_hotend.jpg)](images/public-validation/industry_printer_hotend.jpg) |
| Pinbot mechanical chassis | [![Pinbot mechanical chassis](images/public-validation/industry_pinbot_chassis.jpg)](images/public-validation/industry_pinbot_chassis.jpg) |
| Pedal-driven water pump | [![Pedal-driven water pump](images/public-validation/industry_pedal_water_pump.jpg)](images/public-validation/industry_pedal_water_pump.jpg) |
| Pump callout capacity before and after | [![Pump callout capacity before and after](images/public-validation/industry_pedal_capacity_comparison.jpg)](images/public-validation/industry_pedal_capacity_comparison.jpg) |

### Per-model diagnostics

| Family | Source model | Solids / faces | Native linear dims | BOM tags | Combined diagnostic | Observed s |
|---|---|---:|---:|---:|---|---:|
| hvac | [Air conditioner](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Electric%20equipment/Air%20conditionning.stp) | 1/41 | 7 | — | Pass | 14.3 |
| transmission | [6201-2RS bearing](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Bearings/Ball%20Bearings/6201-2RS_Ball_Bearing.step) | 1/16 | 3 | — | Pass | 15.9 |
| manufacturing | [Cable-chain link](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/cable-chain-links/cable-chain-link-25_5x16x12_5mm.step) | 1/29 | 9 | — | Pass | 17.8 |
| hvac | [Chamfered rectangular bend](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/HVAC/Ducts/Rectangular/Conections/Chamfered_rectangular_bend.step) | 2/52 | 3 | 2/2 | Pass | 8.2 |
| hvac | [Circular reducer bend](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/HVAC/Ducts/Circular/Conections/Circular_bend_reduction.step) | 4/16 | 10 | 4/4 | Pass | 15.5 |
| transmission | [CQRobot geared motor](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/cqrobot_37d/CQRobot_37D_90to1_64CPR.step) | 12/74 | 16 | 12/12 | Pass | 8.1 |
| piping | [DN15 FIG130 fitting](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Pipes%20and%20tubes/DN15_FIG_130.step) | 1/10 | 7 | — | Pass | 38.2 |
| piping | [DN15 stamped flange](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Pipes%20and%20tubes/DN15_Stamped_Flange.step) | 1/19 | 12 | — | Pass | 17.9 |
| building | [Elevator door and trim](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Doors/Metal/Elevator%20doors%20with%20trims.step) | 6/50 | 15 | 6/6 | Pass | 14.6 |
| building | [Six-module glazing facade](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Windows/Glass-skin/Glass%20skin%206%20modules%20and%20sliding%20doors.step) | 35/210 | 15 | 35/35 | Pass | 19.6 |
| instrumentation | [STA-901A GNSS antenna](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Electronics%20Parts/Antennas/Antenna-GNSS-STA-901A.step) | 1/179 | 3 | — | Pass | 29.4 |
| instrumentation | [MB1010 range sensor](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Sensors/Ultrasonic%20Sensors/MaxSonar/MB1010/MaxSonar-MB1010.step) | 1/14 | 4 | — | Pass | 13.2 |
| water/agriculture | [Pedal-driven water pump](https://github.com/Teog-DesignTeam/Locally-made-Pedal-Driven-Pump/blob/a1470bc6370dc8790fa9ce6f08d16ddde9f423de/Pump%20%28Bicycle%20Pump%29%20.step) | 355/4963 | 24 | 22/355 | Partial callouts | 162.0 |
| mechanical assembly | [Pinbot mechanical chassis](https://github.com/Pinbot-factory/pinbot-mechanical/blob/cf7d60f32d797ec3000f145864ad165eadb6aadf/chassis/260627-Pinbot-chassis-180-assembly.step) | 47/1296 | 25 | 47/47 | Pass | 76.5 |
| mechanical assembly | [Pinbot cradle assembly](https://github.com/Pinbot-factory/pinbot-mechanical/blob/cf7d60f32d797ec3000f145864ad165eadb6aadf/cradle/260627-Pinbot-cradle-180-blank-assembly.step) | 22/2150 | 18 | 22/22 | Invalid source BRep | 39.7 |
| manufacturing | [3D printer hotend](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Hotend/hotend-3d-printer.step) | 1/129 | 14 | — | Pass | 13.3 |
| piping | [PVC 32 tee](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Pipes%20and%20tubes/PVC%20Tee%2032mm.step) | 1/25 | 13 | — | Pass | 19.2 |
| electrical | [RJ45 with LEDs](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Electronics%20Parts/Connectors/Ethernet-connectors/rj45-ethernet-PCB-with-leds.step) | 1/75 | 4 | — | Pass | 9.7 |
| electrical | [Schneider mini circuit breaker](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Breakers/Schneider_EZ9F16110_MCB/Schneider_EZ9F16110_MCB.step) | 5/104 | 11 | 5/5 | Pass | 10.5 |
| building | [Adjustable slab scaffolder](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Building%20Construction/Slab%20adjustable%20scaffolder.step) | 1/31 | 24 | — | Pass | 21.1 |
| transmission | [ISO 606 sprocket](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Chains/Sprocket/ISO%20606/Simplex%205x2%2C5/Sprocket%20ISO606%20simplex%205x2%2C5%20z18.step) | 1/133 | 9 | — | Pass | 21.4 |
| electrical | [Switching power supply](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Power%20Supplies/Switching%20power%20supply/Switching%20power%20supply.step) | 9/1573 | 16 | 9/9 | Invalid source BRep | 64.2 |
| piping | [500 L water tank](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Pipes%20and%20tubes/Water%20tank%20500L.step) | 1/13 | 11 | — | Pass | 17.0 |

### Remaining limitations

- The Pinbot cradle and switching-power-supply source BReps are invalid; their saved DXFs pass these extent/layout checks but are reference drawings, not combined passes.
- The water-pump overview retains the full BOM but not full callout coverage. Automatic detail/subassembly sheets and complete ID/leader-crossing validation remain open.
- Five legacy controls were rerun. The mini vacuum pump, optical camera and KP08 bearing housing now have zero text clashes with full callout coverage (7/7, 30/30, 35/35). The square-round duct still differs by about 7.073 mm in source extent; the threaded lead screw produced a native DXF but retains a maximum projected extent difference of about 0.153 mm. No invented edges or relaxed acceptance limits.
- Material, density-derived mass, technical notes and roughness are editable template assumptions, not manufacturer data or engineering approval (particularly for glazing, plastic and electronic assemblies).

### Regression and reproducibility

The complete automated suite: **191 passed, 2 failed** out of 193. Both failures are pre-existing packaging issues (EXE manual staging, `clean_temp_artifacts` signature), not changed here. New regressions verify native small shifts, text envelope and dense callout capacity. Every candidate DXF is independently reopened with the unchanged extent threshold max(0.0002, min(0.05, 0.1% of source span)) mm. See validation data for details and targeted legacy-control retests.

## Earlier independent public dataset (37 models)

37 distinct public metric STEP files (28 added), covering pumps, motors, pneumatic cylinders, bearing housings, couplings, pulleys, machining fixtures, HVAC ducts, sensors and a large worktable assembly. These were not generated dummy blocks. Pinned sources, attribution, licenses, metric evidence and SHA-256 are in [the source manifest](validation_sources.json); all actual per-case audits are in [the validation data](validation_results.json). Original STEP and DXF files are not redistributed.

### Final outcomes

- **35/37 actual DXFs produced; 26/28 newly added.** The industrial Racor and 23.97 MB Mekanika worktable assembly timed out within 180 seconds and are not counted as successful.
- All 35 written DXFs had zero ezdxf structural audit errors. 240 native linear dimensions were measured from actual DXF definition endpoints, all matched planned coordinates, max measurement-record difference 2.85e-13 mm, all displayed labels consistent with numeric rounding.
- In actual readback: one text/outline collision (optical camera), two text/text pairs (mini vacuum pump and KP08 bearing housing), zero outline/text crossing actual border/table grid lines and zero sheet escapes. 32/35 were clean under these checks. Identical same-layer visible/hidden lines: zero; two cases retain four duplicated CENTER marks in total.
- 33/35 orthographic extents fit the source-relative diagnostic bound. 28 cases satisfy the combined source-BRep validity, extent and label/frame checks. This is not manufacturing approval.
- Among 26 newly added files for which both revisions produced DXF, measured text/outline clashes fell from 6 to 1 and text/text pairs from 82 to 2. Some nominal baseline successes actually had empty views and are not valid engineering drawings.

### Real comparisons

| Part / assembly | Actual drawing comparison |
|---|---|
| NIST spectrometer machined block | [![Actual source and outputs](images/public-validation/nist_machined_block.png)](images/public-validation/nist_machined_block.png) |
| NIST Allied-Signal part02 (invalid input BRep) | [![Actual micro-scale recovery](images/public-validation/nist_industrial_allied_part02.jpg)](images/public-validation/nist_industrial_allied_part02.jpg) |
| PTR32 cylinder | [![Actual cylinder](images/public-validation/pneumatic_cylinder_ptr32.jpg)](images/public-validation/pneumatic_cylinder_ptr32.jpg) |
| Hirth face coupling | [![Actual coupling](images/public-validation/hirth_face_coupling.jpg)](images/public-validation/hirth_face_coupling.jpg) |
| Encoder motor (invalid input BRep) | [![Empty release drawing and real recovered output](images/public-validation/encoder_dc_motor.jpg)](images/public-validation/encoder_dc_motor.jpg) |
| HVAC rectangular/circular bend | [![Actual duct](images/public-validation/transverse_duct_bend.jpg)](images/public-validation/transverse_duct_bend.jpg) |

Images are real CLI drawing previews associated with independently reopened DXFs. The NIST source geometry images are independently tessellated with OpenCASCADE. Material, density-derived mass, template notes and roughness are editable defaults, not manufacturer-certified data.

### Geometry and annotation improvements

- Trimmed arc extents, source-supported radial leader anchors and verified hole groups; no invented threads, depths, equal-spacing or chamfer semantics.
- Optimal source BRep bounds, explicit failure on empty unrecovered native projection rather than a false 100 × 100 mm view. Scale-aware small geometry tolerances, bounded centrelines and 20:1 / 50:1 / 100:1 / 200:1 enlargement without changing physical units. Actual R2010/R12 text-height resolution preserved.
- Same-layer duplicate visible and hidden line removal by serialized endpoints; keep visibility semantics. Final multi-view annotation avoidance and common BOM column planning preserve source dimension endpoints.
- True Exact HLR retry when Poly is empty. In requested EXACT mode, low-complexity primary models with a significant measured silhouette discrepancy can be retried through Exact and used only when real recovered geometry matches source extents better.

### Remaining limits

NIST block true exact model extents 6.22665 × 4.12498 × 4.23832 mm; prior candidate front discrepancy 0.071/0.035 mm now remains within reporting resolution. NIST part02 source declares mm, exact 0.282 × 0.117 × 0.052 mm. Old LEFT view was fictitious and empty; real recovered 200:1 drawing has source-supported totals, but input BRep invalid, reference-only. Encoder motor input has 13 solids/241 faces and an invalid BRep; baseline falsely succeeded with empty views, actual Exact retry recovers 23.2 × 19 × 65 mm orthographic extents. Hidden lines are off in the multi-solid assembly default, not a complete manufacturing drawing.

HVAC radius transition extent delta 0.118→0.010 mm, rectangular/circular bend 0.270→0.004 mm. Square-to-round transition still differs by 7.073 mm in front/top; threaded lead screw front/top/left discrepancies ~0.124/0.041/0.153 mm. Both are explicit extent-diagnostic failures. No fabricated outlines. The worktable source audit also timed out, so input topology unconfirmed.

### Per-case validation

| Public source | Solids | Diagnostic outcome | Max actual DXF span delta (mm) | outline/text/grid geometry/grid text/escape | native linear dims | observed seconds |
|---|---:|---|---:|---|---:|---:|
| [nist_scanner_assembly](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/CMU/scanner-2/scanner-all.hh.sat.stp) | 5 | diagnostic pass | 0 | 0/0/0/0/0 | 4 | 8.986 |
| [nist_machined_block](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/CMU/spectrometer/main_blocka_new.hh.sat.stp) | 1 | diagnostic pass | 4.749e-05 | 0/0/0/0/0 | 4 | 14.24 |
| [nist_spectrometer_flange](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/CMU/spectrometer/flange_pt201_11.hh.sat.stp) | 1 | diagnostic pass | 2e-07 | 0/0/0/0/0 | 3 | 8.331 |
| [festo_solenoid_manifold](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electro-pneumatic/Manifolds/FESTO/VALVULA%205-2%20VIAS%20PNEUMATICA%20SIMPLES%20SOLENOIDE.STEP) | 38 | diagnostic pass | 8.171e-06 | 0/0/0/0/0 | 20 | 43.4 |
| [yellow_gearmotor](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/DC%20motor/Yellow_gearmotor/L_shape/Yellow_gearmotor_L.step) | 6 | diagnostic pass | 2.132e-14 | 0/0/0/0/0 | 11 | 7.961 |
| [hvac_radius_transition](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/HVAC/Ducts/Rectangular/Conections/Radius_elbow_transition.step) | 3 | diagnostic pass | 0.009819 | 0/0/0/0/0 | 12 | 13.66 |
| [nist_industrial_allied_part02](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part02/part02.hh.sat.stp) | 1 | reference/input invalid | 6.584e-05 | 0/0/0/0/0 | 4 | 19.36 |
| [linear_slide_mgn5](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Bearings/linear_bearings/LinearSlide-MGN5-Block.step) | 1 | diagnostic pass | 7.105e-14 | 0/0/0/0/0 | 4 | 9.879 |
| [nema_stepper_17](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/Stepper/NEMA/NEMA_17_with_connector.step) | 6 | diagnostic pass | 2.203e-13 | 0/0/0/0/0 | 12 | 45.64 |
| [nist_allied_part03](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part03/part03.hh.sat.stp) | 1 | diagnostic pass | 4.732e-05 | 0/0/0/0/0 | 4 | 14.51 |
| [nist_allied_part05](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part05/part05.hh.sat.stp) | 1 | diagnostic pass | 6.756e-05 | 0/0/0/0/0 | 4 | 18.78 |
| [nist_allied_part06](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part06/part06.hh.sat.stp) | 1 | diagnostic pass | 2.132e-14 | 0/0/0/0/0 | 4 | 10.27 |
| [nist_allied_part07](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part07/part07.hh.sat.stp) | 1 | diagnostic pass | 1.887e-15 | 0/0/0/0/0 | 4 | 7.077 |
| [nist_allied_part11](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part11/part11.hh.sat.stp) | 1 | diagnostic pass | 1.776e-15 | 0/0/0/0/0 | 4 | 8.412 |
| [nist_allied_part12](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part12/part12.hh.sat.stp) | 1 | diagnostic pass | 0.0002843 | 0/0/0/0/0 | 4 | 13.6 |
| [nist_allied_part13](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part13/part13.hh.sat.stp) | 1 | diagnostic pass | 4.9e-05 | 0/0/0/0/0 | 4 | 5.231 |
| [wkt_worktable_assembly](https://raw.githubusercontent.com/mekanika-dev/wkt/8839152eeb607fa1cf63de468c80e3b1398ed8ed/cad/WKT-S%20V2.0.stp) | — | timeout | — | —/—/—/—/— | — | 180.2 |
| [mini_vacuum_pump](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/Vacuum%20Pump/Mini%20vacuum%20pump.step) | 7 | label flag | 3.013e-12 | 0/1/0/0/0 | 15 | 9.277 |
| [encoder_dc_motor](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/DC%20motor/Mabuchi-Encoder/DCMotorEncoder.step) | 13 | reference/input invalid | 2.43e-05 | 0/0/0/0/0 | 6 | 41.24 |
| [blower_fan](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/fans/blower-50x50mm.step) | 2 | diagnostic pass | 1.421e-14 | 0/0/0/0/0 | 4 | 8.207 |
| [pneumatic_cylinder_ptr32](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electro-pneumatic/Cylinders/PTR-32-25-CYLINDER.STEP) | 7 | diagnostic pass | 7.816e-14 | 0/0/0/0/0 | 12 | 11.82 |
| [square_round_duct](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/HVAC/Ducts/Rectangular_circular/Square_round_transition_duct.step) | 4 | extent flag | 7.073 | 0/0/0/0/0 | 17 | 12.69 |
| [hirth_face_coupling](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Coupling/Hirth-joint/Hirth-joint-sample_D20x8_T16x60.step) | 1 | diagnostic pass | 0.0004509 | 0/0/0/0/0 | 3 | 9.621 |
| [pillow_block_kp08](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Mountings/KP08/KP08.step) | 35 | label flag | 4.356e-12 | 0/1/0/0/0 | 8 | 17.87 |
| [gantry_plate](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Mountings/Gantry_plate/Gantry_plate_20mm_v_slot.step) | 2 | diagnostic pass | 1.421e-14 | 0/0/0/0/0 | 7 | 8.021 |
| [linear_bearing_sc8uu](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Mountings/SC8UU/SC8UU.step) | 3 | diagnostic pass | 8.995e-12 | 0/0/0/0/0 | 4 | 7.35 |
| [toothed_pulley_gt2](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Pulleys/GT2_16T.step) | 1 | diagnostic pass | 1.93e-06 | 0/0/0/0/0 | 3 | 12.59 |
| [industrial_racor](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Racor/Racor.step) | 1 | timeout | — | —/—/—/—/— | — | 180.3 |
| [threaded_lead_screw](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Fasteners/Z_Axis/TR8x1%2C5x270_zaxis_threaded.step) | 1 | extent flag | 0.1525 | 0/0/0/0/0 | 4 | 115.1 |
| [em286_stepper](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/Stepper/EM-286/EM-286.step) | 10 | diagnostic pass | 2.316e-05 | 0/0/0/0/0 | 14 | 12.89 |
| [shaft_flexible_coupler](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Fasteners/Shaft%20Couplers%20%26%20Dowel%20Pins/Zaxis_coupling_5x8mm.step) | 3 | diagnostic pass | 0.001146 | 0/0/0/0/0 | 3 | 12.28 |
| [ultrasonic_sensor_assembly](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Sensors/Ultrasonic%20Sensors/HC-SR04.step) | 1 | diagnostic pass | 7.105e-15 | 0/0/0/0/0 | 11 | 13.03 |
| [optical_camera_assembly](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Sensors/Cameras/Wide-170-Angle-Raspi-Camera.step) | 30 | label flag | 7.105e-15 | 1/0/0/0/0 | 5 | 14.35 |
| [ir_reflective_sensor](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electronics%20Parts/Optical/Reflective%20sensor/Component_IR.step) | 1 | diagnostic pass | 3.553e-15 | 0/0/0/0/0 | 4 | 4.359 |
| [rotary_potentiometer](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electronics%20Parts/Potentiometer/Potentiometer.step) | 9 | diagnostic pass | 2.309e-06 | 0/0/0/0/0 | 4 | 10.04 |
| [transverse_duct_bend](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/HVAC/Ducts/Rectangular_circular/Rectangular_circular_bend.step) | 2 | diagnostic pass | 0.003993 | 0/0/0/0/0 | 8 | 9.538 |
| [vslot_extrusion](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Mountings/2020_V-slot_Al_extrusion/2020x50_V_slot_profile-Part.step) | 1 | diagnostic pass | 4.974e-14 | 0/0/0/0/0 | 6 | 4.444 |

### Method and reproduction

Independent source STEPControl_Reader, exact BRep bounds and validity; actual LINE/ARC/CIRCLE extents partitioned per orthographic view in the reopened DXF, native dimension endpoints remeasured, font-metric text rectangles and sampled contours/table lines tested. Extent sensitivity max(0.0002, min(0.05, 0.1% of source span)) mm is a diagnostic criterion, not a manufacturing tolerance. Text near-grazing allowance 0.25 paper mm, pair clash threshold 15% of smaller rectangle. Fonts and design intent require CAD review.

Obtain a source from the manifest and verify its hash. Install repo dependencies and execute:

```bash
python main.py convert source.step -o result.dxf --mode assembly_only --no-cache --json --json-out result.json --preview result.png
```

Times are observed concurrent CLI timings, not isolated performance benchmarks. No generalized speed-up or certified manufacturing approval is asserted. All 37 were exercised; font-sensitive cases and three duct fallback cases were re-run on the relevant final code, and other unaffected paths retain verified equivalent outputs.

Full repository suite initially 185/190 passed, 5 failed. The unchanged baseline reproduced the stale exact flanged-cap label expectation and two release packaging failures; cache version expectation and empty mocked HLR behavior were aligned with the changed correct contract. Targeted freeze retest 13/13 passed, including these three and new source geometry/export tests. Two pre-existing packaging failures untouched. The full suite was not rerun after the final scoped changes, so this is not a claim of an actual 188/190 full-suite run.

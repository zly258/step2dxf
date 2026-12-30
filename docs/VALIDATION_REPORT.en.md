# Independent public STEP engineering drawing validation

This report uses two distinct sets of **60 unique public metric STEP files**. The new cross-industry cohort was fully rerun on the final candidate; the earlier 37-file cohort is recorded separately and is not claimed to have been completely retested. Source STEP and DXF files are not redistributed. See the [pinned sources, licenses and attribution](validation_sources.json) and [independent native-DXF evidence](validation_results.json).

## Cross-industry validation: 23 new models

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

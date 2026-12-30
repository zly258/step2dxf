# 真实公开 STEP 工程出图验证报告

本报告使用 37 个 SHA256 不重复的公开公制 STEP 文件，其中 28 个新增；包含泵、电机、气缸、轴承座、联轴器、齿带轮、机械加工件、工业风管、传感器和大型工作台装配。不是程序自造的简单块。公制声明、确切来源、许可、贡献者出处和哈希见 [来源清单](validation_sources.json)；逐实例实际结果和独立读取明细见 [验证数据](validation_results.json)。原始 STEP 和 DXF 文件不随仓库分发。

## 最终结果

- **35/37 生成实际 DXF；新增 26/28。** 工业 Racor 和 Mekanika 23.97 MB 工作台在 180 秒有限预算内未完成，不计成功。
- 35 个写出的 DXF 结构审计均为 0 错误。240 个原生线性尺寸使用真实 DXF 定义端点重测，全部与计划定义点一致，最大记录误差 2.85×10⁻¹³ mm，显示标签全部处在其数值舍入范围内。
- 35 个图实际抽检：文字压轮廓 1 个（光学相机）；文字重叠 2 对（微型真空泵、KP08 轴承座）；轮廓/文字穿图框或表格线 0，越框 0。32/35 图在这组检测中为零冲突。可见/隐藏层精确重复线 0；NIST part02 和超声传感器仍各有 2 根重复 CENTER 中心标记。
- 33/35 正交跨度落在源大小相关的诊断限内。独立源 BRep、几何跨度、文字/图框诊断交集为 **28 个**；这不是制造级图纸验收。
- 针对 26 个原版和候选都生成的新增文件，在相同检测方法下文字压轮廓 6→1，文字重叠 82→2。原版部分“生成成功”实际上含空视图，因此不把原版返回码直接当作有效出图。

## 真实对比

| 零件 / 装配 | 实际前后对比 |
|---|---|
| NIST 光谱仪加工件 | [![原始STEP及前后图](images/public-validation/nist_machined_block.png)](images/public-validation/nist_machined_block.png) |
| NIST Allied-Signal part02（源BRep无效） | [![实际微尺度恢复](images/public-validation/nist_industrial_allied_part02.jpg)](images/public-validation/nist_industrial_allied_part02.jpg) |
| PTR32 气缸 | [![实际气缸](images/public-validation/pneumatic_cylinder_ptr32.jpg)](images/public-validation/pneumatic_cylinder_ptr32.jpg) |
| Hirth 齿式联轴器 | [![实际联轴器](images/public-validation/hirth_face_coupling.jpg)](images/public-validation/hirth_face_coupling.jpg) |
| 编码电机（源BRep无效） | [![原版空图与实际恢复](images/public-validation/encoder_dc_motor.jpg)](images/public-validation/encoder_dc_motor.jpg) |
| HVAC 矩圆弯头 | [![实际风管](images/public-validation/transverse_duct_bend.jpg)](images/public-validation/transverse_duct_bend.jpg) |

图片来自真实 CLI 计算后的图纸预览，所有候选 DXF 都另行读取核验；NIST 源图是独立 OpenCASCADE 剖分渲染。截图中的模板材质、质量、技术要求、粗糙度等为可编辑模板内容，不代表原厂家认证。

## 几何及标注改进

- 准确处理截断圆弧范围和真实半径箭头，抑制没有来源证据的螺纹/深度/均布/倒角定义。
- 主模型使用精确分析包围盒；若所有实际可见几何恢复失败则返回明确错误，不再生成 100×100mm 假空视图。微尺寸适配真实弦差、边长、中心线及 20:1 / 50:1 / 100:1 / 200:1 合理放大；真实模型不缩放。R2010 与 R12 保存后实际文字高度回读一致，避免固定 0.2mm 模型字号令微型标注放大。
- 真正按同层、相同序列化端点去除可见/隐藏重复线；保留不同可见性。整图多视图避让和统一多列 BOM 布局保留原始标注定义点。
- Poly 投影为空时尝试实际 Exact HLR。严格 EXACT 设置下，仅低复杂度主模型的真实 Poly 跨度偏差显著时作 Exact 重试，实际恢复轮廓跨度改善才采用。

## 关键未验收情况

NIST 加工件真实精确范围 6.22665×4.12498×4.23832mm，旧候选主视图偏差 0.071/0.035mm，最终记录精度下三个正交跨度一致。NIST part02 源声明 mm、精确范围约 0.282×0.117×0.052mm；旧版 LEFT 伪造空图，候选恢复后使用 200:1 放大和真实总体尺寸，源本身无效，仅参考。编码电机源本身无效（13实体/241面），旧版四视图均为空却返回成功；真实 Exact 回退恢复 23.2×19×65mm 主/俯/左跨度，但多体装配默认关闭隐藏线，不算完整制造图。

HVAC 半径过渡误差 0.118→0.010mm，矩圆弯头 0.270→0.004mm。方圆过渡 FRONT/TOP 仍差 7.073mm；螺纹丝杠 FRONT/TOP/LEFT 仍差约 0.124/0.041/0.153mm，两件明确未通过几何跨度诊断。没有填充假轮廓。大型工作台源读回也超时，无法确认拓扑；保留失败，不缩减成简单替代模型。

## 逐例结果

| 真实来源 | 源实体 | 诊断状态 | 实际DXF最大跨度差(mm) | 压轮廓/文字重叠/轮廓穿线/文字穿线/越框 | 原生线性尺寸 | 秒(实际并发) |
|---|---:|---|---:|---|---:|---:|
| [nist_scanner_assembly](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/CMU/scanner-2/scanner-all.hh.sat.stp) | 5 | 诊断通过 | 0 | 0/0/0/0/0 | 4 | 8.986 |
| [nist_machined_block](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/CMU/spectrometer/main_blocka_new.hh.sat.stp) | 1 | 诊断通过 | 4.749e-05 | 0/0/0/0/0 | 4 | 14.24 |
| [nist_spectrometer_flange](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/CMU/spectrometer/flange_pt201_11.hh.sat.stp) | 1 | 诊断通过 | 2e-07 | 0/0/0/0/0 | 3 | 8.331 |
| [festo_solenoid_manifold](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electro-pneumatic/Manifolds/FESTO/VALVULA%205-2%20VIAS%20PNEUMATICA%20SIMPLES%20SOLENOIDE.STEP) | 38 | 诊断通过 | 8.171e-06 | 0/0/0/0/0 | 20 | 43.4 |
| [yellow_gearmotor](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/DC%20motor/Yellow_gearmotor/L_shape/Yellow_gearmotor_L.step) | 6 | 诊断通过 | 2.132e-14 | 0/0/0/0/0 | 11 | 7.961 |
| [hvac_radius_transition](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/HVAC/Ducts/Rectangular/Conections/Radius_elbow_transition.step) | 3 | 诊断通过 | 0.009819 | 0/0/0/0/0 | 12 | 13.66 |
| [nist_industrial_allied_part02](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part02/part02.hh.sat.stp) | 1 | 参考/输入异常 | 6.584e-05 | 0/0/0/0/0 | 4 | 19.36 |
| [linear_slide_mgn5](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Bearings/linear_bearings/LinearSlide-MGN5-Block.step) | 1 | 诊断通过 | 7.105e-14 | 0/0/0/0/0 | 4 | 9.879 |
| [nema_stepper_17](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/Stepper/NEMA/NEMA_17_with_connector.step) | 6 | 诊断通过 | 2.203e-13 | 0/0/0/0/0 | 12 | 45.64 |
| [nist_allied_part03](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part03/part03.hh.sat.stp) | 1 | 诊断通过 | 4.732e-05 | 0/0/0/0/0 | 4 | 14.51 |
| [nist_allied_part05](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part05/part05.hh.sat.stp) | 1 | 诊断通过 | 6.756e-05 | 0/0/0/0/0 | 4 | 18.78 |
| [nist_allied_part06](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part06/part06.hh.sat.stp) | 1 | 诊断通过 | 2.132e-14 | 0/0/0/0/0 | 4 | 10.27 |
| [nist_allied_part07](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part07/part07.hh.sat.stp) | 1 | 诊断通过 | 1.887e-15 | 0/0/0/0/0 | 4 | 7.077 |
| [nist_allied_part11](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part11/part11.hh.sat.stp) | 1 | 诊断通过 | 1.776e-15 | 0/0/0/0/0 | 4 | 8.412 |
| [nist_allied_part12](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part12/part12.hh.sat.stp) | 1 | 诊断通过 | 0.0002843 | 0/0/0/0/0 | 4 | 13.6 |
| [nist_allied_part13](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/Allied-Signal/part13/part13.hh.sat.stp) | 1 | 诊断通过 | 4.9e-05 | 0/0/0/0/0 | 4 | 5.231 |
| [wkt_worktable_assembly](https://raw.githubusercontent.com/mekanika-dev/wkt/8839152eeb607fa1cf63de468c80e3b1398ed8ed/cad/WKT-S%20V2.0.stp) | — | 超时 | — | —/—/—/—/— | — | 180.2 |
| [mini_vacuum_pump](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/Vacuum%20Pump/Mini%20vacuum%20pump.step) | 7 | 文字未通过 | 3.013e-12 | 0/1/0/0/0 | 15 | 9.277 |
| [encoder_dc_motor](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/DC%20motor/Mabuchi-Encoder/DCMotorEncoder.step) | 13 | 参考/输入异常 | 2.43e-05 | 0/0/0/0/0 | 6 | 41.24 |
| [blower_fan](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/fans/blower-50x50mm.step) | 2 | 诊断通过 | 1.421e-14 | 0/0/0/0/0 | 4 | 8.207 |
| [pneumatic_cylinder_ptr32](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electro-pneumatic/Cylinders/PTR-32-25-CYLINDER.STEP) | 7 | 诊断通过 | 7.816e-14 | 0/0/0/0/0 | 12 | 11.82 |
| [square_round_duct](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/HVAC/Ducts/Rectangular_circular/Square_round_transition_duct.step) | 4 | 跨度未通过 | 7.073 | 0/0/0/0/0 | 17 | 12.69 |
| [hirth_face_coupling](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Coupling/Hirth-joint/Hirth-joint-sample_D20x8_T16x60.step) | 1 | 诊断通过 | 0.0004509 | 0/0/0/0/0 | 3 | 9.621 |
| [pillow_block_kp08](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Mountings/KP08/KP08.step) | 35 | 文字未通过 | 4.356e-12 | 0/1/0/0/0 | 8 | 17.87 |
| [gantry_plate](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Mountings/Gantry_plate/Gantry_plate_20mm_v_slot.step) | 2 | 诊断通过 | 1.421e-14 | 0/0/0/0/0 | 7 | 8.021 |
| [linear_bearing_sc8uu](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Mountings/SC8UU/SC8UU.step) | 3 | 诊断通过 | 8.995e-12 | 0/0/0/0/0 | 4 | 7.35 |
| [toothed_pulley_gt2](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Pulleys/GT2_16T.step) | 1 | 诊断通过 | 1.93e-06 | 0/0/0/0/0 | 3 | 12.59 |
| [industrial_racor](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Racor/Racor.step) | 1 | 超时 | — | —/—/—/—/— | — | 180.3 |
| [threaded_lead_screw](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Fasteners/Z_Axis/TR8x1%2C5x270_zaxis_threaded.step) | 1 | 跨度未通过 | 0.1525 | 0/0/0/0/0 | 4 | 115.1 |
| [em286_stepper](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/Stepper/EM-286/EM-286.step) | 10 | 诊断通过 | 2.316e-05 | 0/0/0/0/0 | 14 | 12.89 |
| [shaft_flexible_coupler](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Fasteners/Shaft%20Couplers%20%26%20Dowel%20Pins/Zaxis_coupling_5x8mm.step) | 3 | 诊断通过 | 0.001146 | 0/0/0/0/0 | 3 | 12.28 |
| [ultrasonic_sensor_assembly](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Sensors/Ultrasonic%20Sensors/HC-SR04.step) | 1 | 诊断通过 | 7.105e-15 | 0/0/0/0/0 | 11 | 13.03 |
| [optical_camera_assembly](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Sensors/Cameras/Wide-170-Angle-Raspi-Camera.step) | 30 | 文字未通过 | 7.105e-15 | 1/0/0/0/0 | 5 | 14.35 |
| [ir_reflective_sensor](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electronics%20Parts/Optical/Reflective%20sensor/Component_IR.step) | 1 | 诊断通过 | 3.553e-15 | 0/0/0/0/0 | 4 | 4.359 |
| [rotary_potentiometer](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Electronics%20Parts/Potentiometer/Potentiometer.step) | 9 | 诊断通过 | 2.309e-06 | 0/0/0/0/0 | 4 | 10.04 |
| [transverse_duct_bend](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/HVAC/Ducts/Rectangular_circular/Rectangular_circular_bend.step) | 2 | 诊断通过 | 0.003993 | 0/0/0/0/0 | 8 | 9.538 |
| [vslot_extrusion](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Mountings/2020_V-slot_Al_extrusion/2020x50_V_slot_profile-Part.step) | 1 | 诊断通过 | 4.974e-14 | 0/0/0/0/0 | 6 | 4.444 |

## 验证方法及复现

独立使用 OCP STEPControl_Reader + BRepBndLib.AddOptimal_s 读取源边界，并检查 BRep 拓扑；再使用 ezdxf 真实读取写出的 DXF，按 LINE/ARC/CIRCLE 真实几何分配正交视图、计算源尺寸差；使用真实文字矩形、Shapely 采样轮廓和表/框实际边线检查重叠。诊断限为 max(0.0002, min(0.05, 0.1% 源跨度)) mm，仅用于检测明显异常，不是公差或认证。文字近边擦过容差 0.25 纸面mm、两字框交面积超过较小字框 15% 记重叠，实际 CAD 字体与轮廓可略异。

安装仓库要求的 OpenCASCADE Python 绑定及 ezdxf/Shapely 后，按清单链接下载经哈希校验的源文件，独立目录中运行：

```bash
python main.py convert source.step -o result.dxf --mode assembly_only --no-cache --json --json-out result.json --preview result.png
```

全部真实数据使用相同模型单位 mm，按实际 CLI 进行有限并发与超时控制。每例的实际阶段耗时仅为观测数据，不是公平隔离性能基准，不宣称全面提速；35图结构审计也不是 GD&T、隐藏线全语义或制造批准。

全仓测试首次 190 项：185 通过、5 失败。公开原版复验相同五项时法兰端盖旧硬编码标签断言及两个发布脚本失败可复现；冻结后修正过期缓存key断言、合法均布标签期望、空虚拟HLR的明确拒绝语义和新的几何/导出回归，定向 13/13 通过。两个旧发行包装失败未改。未把未完整重跑的整套宣称为 188/190 通过。

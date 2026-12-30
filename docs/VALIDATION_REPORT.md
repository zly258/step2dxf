# 真实公开 STEP 工程出图验证报告

源清单累计 **73 个 SHA256 不重复、原始 STEP 声明公制 mm 的公开源模型**。本次13个新案例均实际重测，另复验旧方圆过渡、丝杠等控制件以及泵的4个源实体详图；较早23与37例保留其原始实测，不假称全部复跑。原文件与 DXF 不随报告分发。[源、许可证、贡献者与哈希](validation_sources.json) · [实际独立读回数据](validation_results.json)。

## 精确几何与选定零件详图实测

新增源来自公开 FreeCAD Library 和 NIST VDS/STI 工程 CAD 档案，覆盖建筑钢板、暖通、连接件、电气安装、家用设备、装配与工业机械零件。NIST 档案为参考设计数据，不能宣称真实在役设备；其第三方原始设计权利未单独确认，仅公开统计及链接，不发布这些源图。源声明 mm，未从英制自行转换，档案设计的名义单位不另行猜测。

| 同源实测诊断（13 个新源） | 原版 | 最终候选 |
|---|---:|---:|
| 180 秒内真实生成 DXF | 13/13 | 13/13 |
| 结构审计错误 | 0 | 0 |
| 三正交跨度通过 | 12/13 | 13/13 |
| 实际原生线性尺寸端点与舍入一致 | 147/149 | 148/148 |
| 文字重叠、压轮廓、越框、表框冲突 | 0 | 0 |
| 综合诊断（含源 BRep 有效及件号覆盖） | 11/13 | **12/13** |

新组最大实际跨度差 **0.009815 mm**。NIST VDS 压缩机源 BRep 本身无效（255面），其投影、结构和23原生尺寸读回通过，但仅参考、不算综合通过。结构/几何跨度/文字诊断不等于制造授权、GD&T或完整细部尺寸覆盖。

### 三类具体修复

1. **修剪 B 样条真实边界，而非松包围盒：** 旧方圆过渡所报 7.073 mm 的 X 差异不是确认的丢轮廓。OCCT AddOptimal 给 X=-6.896625…300.177369 mm，独立原始 BRep 外部支撑平面距离极值为 -0.000000268…300.000632 mm，另用0.005 mm网格的189,474节点确认相同X极值。实际原版和候选DXF X 都约300 mm，独立三视图最大差约0.007392 mm；原版 JSON 按松包围盒误记307.074，候选300.001。仅在有效、≤80面且含自由曲面的本体查询六个外部支撑平面，检查见证点和距离，全组成立才收紧；失败保持保守包围盒。4个实体、46面及原始DXF维持全部17个线性尺寸，未补画轮廓。
2. **细长螺旋真实短边不再误删：** 720面丝杠原0.1 mm线段筛选抹除真实可见极值。保持原网格，精确模式、自由曲面 Poly 正交视图在长短比≥20时按短边适配线段阈值。实际最大正交跨度差 0.152531→0.000231 mm，独立源支撑跨度 8.1097277×8.1097308×251.25 mm。原版4个原生线性尺寸，候选3个（8.1、251.2、8.1）；细部覆盖少1项、未认证螺纹规格。真实CLI 112.3→120.6秒（并发负荷不同，不作提速承诺），保留更多源几何线段。
3. **宽板不再误当细长件自动折断：** 840×2000×25 mm屋面钢板在旧版错误缩短840 mm横向宽度至662 mm，两原生尺寸端点与标称值差178 mm。候选按源三维真实长细比判定折断，完整三正交跨度误差约1e-12 mm，8/8原生线性尺寸端点/舍入一致，ISO也恢复完整展示。既有真正细长梁柱折断功能与显示真长度仍通过回归；JSON现在明确记录故意折断的视图，不能把缩短的原生端点当源空间量测。

### 从大装配直接生成指定原始件号详图

新增 CLI 单件选择，避免为了看漏标件号而出全355张图。先 `inspect` 或读取总览JSON的 `bom_annotation_coverage.unannotated_item_ids`，再运行：

```bash
python main.py convert pump.step --part-seq 38 -o pump_38.dxf --preview pump_38.png --json
```

只加载指定原始 BOM 序号的源实体；不接受自定义 BOM、目录批量或不存在的序号来猜测几何。以原始355实体泵（总览仅22个件号）的4个原未标实体实测：

| 原始序号 | 源实体/面 | 源实际空间跨度 (mm，XYZ) | 原生线性 | 综合诊断 |
|---|---:|---|---:|---|
| 38 | 1/21 | 55×49.870799×55 | 11/11 | 通过 |
| 39 | 1/5 | 48×18.232980×48 | 6/6 | 通过 |
| 55 | 1/199 | 35×35×3 | 3/3 | 通过 |
| 73 | 1/12 | 22×22×6 | 3/3 | 通过 |

4张详图均独立读回1个有效源实体，23/23原生线性尺寸一致，文字布局通过。第55件旧总览BOM快包围盒显示37.9×37.9×6.7，真实源详图35×35×3；**详图尺寸/标题已改用当前源紧包围盒，原总BOM快速索引尺寸并未全部修正**。333件原未标序号只示范4张独立详图，不宣称总装全部覆盖或已自动生成所有子装配。图纸模板材料、重量、技术要求及粗糙度仍是可编辑默认值，非来源认证。

### 真实效果图

下图为真实原始 BRep 渲染或实际 CLI 前后图纸，对应原生 DXF 已独立读回，并非绘制虚构工程图。源许可和作者记录在[来源清单](validation_sources.json)。

| 证据 | 真实结果 |
|---|---|
| 方圆过渡实际模型和出图 | [![方圆过渡实际模型和出图](images/public-validation/quality_square_round_duct.jpg)](images/public-validation/quality_square_round_duct.jpg) |
| 丝杠实际前后出图 | [![丝杠实际前后出图](images/public-validation/quality_threaded_lead_screw_comparison.jpg)](images/public-validation/quality_threaded_lead_screw_comparison.jpg) |
| 屋面钢板折断修复 | [![屋面钢板折断修复](images/public-validation/quality_roof_steel_sheets_comparison.jpg)](images/public-validation/quality_roof_steel_sheets_comparison.jpg) |
| 真实多体风管 | [![真实多体风管](images/public-validation/quality_extended_duct_bend.jpg)](images/public-validation/quality_extended_duct_bend.jpg) |
| 真实立柱连接件 | [![真实立柱连接件](images/public-validation/quality_ppa_column_connector.jpg)](images/public-validation/quality_ppa_column_connector.jpg) |
| 泵原始件号的四张详图 | [![泵原始件号的四张详图](images/public-validation/quality_pump_selected_details.jpg)](images/public-validation/quality_pump_selected_details.jpg) |

### 新增逐模型结果

CLI秒为实际同机但有限并发观测，不比较绝对速度。阈值沿用 max(0.0002, min(0.05, 源跨度×0.001)) mm，非制造公差。

| 模型/来源 | 实体/面 | 原生线性尺寸 | 最大跨度差(mm) | 综合诊断 | CLI秒 |
|---|---:|---:|---:|---|---:|
| [加长矩形风管弯头](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/HVAC/Ducts/Rectangular/Conections/Extended_retangular_bend.step) | 4/76 | 10/10 | 4.45262e-05 | 通过 | 8.4 |
| [折叠桌装配](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Industrial%20Design/Tables/Wooden%20Folding%20Table.step) | 14/116 | 15/15 | 3.40797e-05 | 通过 | 8.5 |
| [EN60715 DIN导轨](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Mountings/DIN%20rail%20EN60715/din_rail.step) | 1/30 | 6/6 | 0 | 通过 | 9.2 |
| [洗衣设备](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Industrial%20Design/Appliances/LaundryMachine_600mm.step) | 1/31 | 18/18 | 0 | 通过 | 9.5 |
| [立柱连接件](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Industrial%20Design/Connectors/Ironsmith%20Parts/PPA100.step) | 1/32 | 10/10 | 2.84217e-14 | 通过 | 9.5 |
| [屋面压型钢板](https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Roof/steel-sheets-2000mm.step) | 1/62 | 8/8 | 9.98313e-13 | 通过 | 11.3 |
| [STI阀门参考模型](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/STEP/STI/valve/valve.stp) | 1/44 | 4/4 | 3.55271e-15 | 通过 | 11.8 |
| [VDS腔体](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/VDS/chamber/chamber.stp) | 1/50 | 18/18 | 0.00981477 | 通过 | 19.3 |
| [VDS机柜参考件](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/VDS/compcab/compcab.stp) | 1/170 | 11/11 | 3.41061e-13 | 通过 | 14.8 |
| [VDS压缩机参考件](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/VDS/compressor/compressor.stp) | 1/255 | 23/23 | 0.000207293 | 源BRep无效 | 24.9 |
| [VDS叶轮](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/VDS/impeller/impeller.stp) | 1/89 | 7/7 | 3.43273e-05 | 通过 | 10.5 |
| [VDS叶轮壳体](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/VDS/impeller_housing/impeller_housing.stp) | 1/8 | 6/6 | 4.56801e-05 | 通过 | 6.8 |
| [VDS电机法兰](https://raw.githubusercontent.com/usnistgov/engineering-design-models/dc4ed1c352bfa7fa0976c6abc6074a7a40aa1d5a/models/VDS/motor_flange/motor_flange.stp) | 1/17 | 12/12 | 4.71498e-05 | 通过 | 7.4 |

### 回归

最终代码全仓197项：**195通过、2失败**（166.68秒）。两项为历史既有发行包装脚本验证：EXE使用手册staging、`clean_temp_artifacts` 参数签名。四项新增回归和既有真细长梁/柱折断测试均通过；未改发布脚本。另复验旧GNSS与微型泵均通过综合诊断。

## 既有跨行业实测记录：23 个模型

建筑设施、暖通、工业管道、机械传动、电气电子、仪表、制造设备、农业水利和机械装配共 9 个用途族。最大建筑模型长 7,498 mm、35 个实体；脚踏泵整机 355 个实体、4,963 个 BRep 面；底盘 47 个实体、1,296 面。均为公开源 CAD，不是自造块或尺寸变体凑数。

| 实际检测 | 更改前 | 最终候选 |
|---|---:|---:|
| 180 秒上限内实际生成 DXF | 23/23 | 23/23 |
| ezdxf 结构错误 | 0 | 0 |
| 正交跨度符合源相关诊断限 | 22/23 | 23/23 |
| 文字压可见轮廓 | 4 | 0 |
| 文字重叠对 | 2,809 | 0 |
| 文字、轮廓、纸框组合诊断无冲突 | 15/23 | 23/23 |
| 源 BRep 有效、投影/文字/图框合格、实际尺寸验证、件号覆盖完整的组合诊断 | 14/23 | **20/23** |

最终输出的 **273/273 个原生线性尺寸**从 DXF 定义端点独立重测，均与计划坐标及显示舍入一致，最大测量记录差 2.27×10⁻¹³ mm。所有图的可见/隐藏/CENTER层精确重复线均为 0，实际正交跨度最大差 0.03030 mm。18 个图具有隐藏层实体；大型装配默认不显示隐藏线，不能据此视为制造图全面验证。文字检查不等于所有引线交叉、尺寸覆盖或 GD&T 认证。

### 基于真实失败的修正

- 保留自动标注已经规划好的小位移，原生 DXF 导出不再悄悄回到尺寸中点；用真实 MTEXT 字体包络规划横、纵尺寸。CQRobot 电机、RJ45、脚手架等文字重叠，以及玻璃幕墙、Pinbot 等压线均消除。
- 对紧凑且受控复杂度的精确模式 Poly HLR 使用源短边约束精度。GNSS 天线顶视图跨度差 0.0713/0.0357 mm → 0/0 mm；保留 44、44、40.8 mm 三个总尺寸，旧 8 个线性尺寸中的另外 5 个不再自动生成，细部尺寸覆盖仍须人工核查。更复杂丝杠不强制无限加密。
- **大装配件号容量控制：** 脚踏水泵原来 355 个件号与 24 个原生线性尺寸导致 2,803 对文字冲突和 1 个压轮廓。仅件号需求超过三倍可用外围槽容量才降级为部分总览，普通适中拥挤继续全局避让且不删件号。最终根据实际可用外围/间距优先保留 22 个主要件号、全部 24 个线性尺寸和实际 DXF 中的完整 355 行 BOM，重叠与压轮廓均为 0。JSON 明确列出 333 个未标件号，图纸汇总栏注明部分标注；此图仅为总览，必须拆分子装配/详图补齐件号，未计入完整组合通过。相同 180 秒预算下基线 161.5s，候选 162.0s；最终严重超量分支再次实测 92.6s，件号覆盖、全部尺寸记录和视图布置完全一致，独立读回仍无冲突。这些是并发条件不同的观测值，不是隔离性能基准。

### 真实图形对比

左侧从原始 STEP 独立读取 BRep 并以深度缓冲渲染，右侧为最终 CLI 真实工程图预览；相应 DXF 已独立读回，不使用渲染生成的虚构图纸。源文件信用与许可见每个条目的源清单。

| 案例 | 原模型与实际出图 |
|---|---|
| 六模块玻璃幕墙 | [![六模块玻璃幕墙](images/public-validation/industry_glazing_facade.jpg)](images/public-validation/industry_glazing_facade.jpg) |
| DN15 FIG130 管件 | [![DN15 FIG130 管件](images/public-validation/industry_dn15_fig130.jpg)](images/public-validation/industry_dn15_fig130.jpg) |
| ISO 606 链轮 | [![ISO 606 链轮](images/public-validation/industry_sprocket_18.jpg)](images/public-validation/industry_sprocket_18.jpg) |
| CQRobot 减速电机 | [![CQRobot 减速电机](images/public-validation/industry_cqrobot_gear_motor.jpg)](images/public-validation/industry_cqrobot_gear_motor.jpg) |
| Schneider 微型断路器 | [![Schneider 微型断路器](images/public-validation/industry_schneider_mcb.jpg)](images/public-validation/industry_schneider_mcb.jpg) |
| STA-901A GNSS 天线 | [![STA-901A GNSS 天线](images/public-validation/industry_gnss_antenna.jpg)](images/public-validation/industry_gnss_antenna.jpg) |
| 3D 打印机热端 | [![3D 打印机热端](images/public-validation/industry_printer_hotend.jpg)](images/public-validation/industry_printer_hotend.jpg) |
| Pinbot 机械底盘 | [![Pinbot 机械底盘](images/public-validation/industry_pinbot_chassis.jpg)](images/public-validation/industry_pinbot_chassis.jpg) |
| 脚踏水泵整机 | [![脚踏水泵整机](images/public-validation/industry_pedal_water_pump.jpg)](images/public-validation/industry_pedal_water_pump.jpg) |
| 脚踏泵件号容量前后对比 | [![脚踏泵件号容量前后对比](images/public-validation/industry_pedal_capacity_comparison.jpg)](images/public-validation/industry_pedal_capacity_comparison.jpg) |

### 逐模型实测结果

| 用途族 | 来源模型 | 实体/面 | 原生线性尺寸 | 件号覆盖 | 组合诊断 | 实测秒 |
|---|---|---:|---:|---:|---|---:|
| 暖通 | [空调机](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Electric%20equipment/Air%20conditionning.stp) | 1/41 | 7 | — | 通过 | 14.3 |
| 机械传动 | [6201-2RS 轴承](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Bearings/Ball%20Bearings/6201-2RS_Ball_Bearing.step) | 1/16 | 3 | — | 通过 | 15.9 |
| 制造设备 | [拖链链节](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/cable-chain-links/cable-chain-link-25_5x16x12_5mm.step) | 1/29 | 9 | — | 通过 | 17.8 |
| 暖通 | [倒角矩形风管弯头](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/HVAC/Ducts/Rectangular/Conections/Chamfered_rectangular_bend.step) | 2/52 | 3 | 2/2 | 通过 | 8.2 |
| 暖通 | [变径圆风管弯头](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/HVAC/Ducts/Circular/Conections/Circular_bend_reduction.step) | 4/16 | 10 | 4/4 | 通过 | 15.5 |
| 机械传动 | [CQRobot 减速电机](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Motors/cqrobot_37d/CQRobot_37D_90to1_64CPR.step) | 12/74 | 16 | 12/12 | 通过 | 8.1 |
| 工业管道 | [DN15 FIG130 管件](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Pipes%20and%20tubes/DN15_FIG_130.step) | 1/10 | 7 | — | 通过 | 38.2 |
| 工业管道 | [DN15 冲压法兰](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Pipes%20and%20tubes/DN15_Stamped_Flange.step) | 1/19 | 12 | — | 通过 | 17.9 |
| 建筑设施 | [电梯门及门套](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Doors/Metal/Elevator%20doors%20with%20trims.step) | 6/50 | 15 | 6/6 | 通过 | 14.6 |
| 建筑设施 | [六模块玻璃幕墙](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Windows/Glass-skin/Glass%20skin%206%20modules%20and%20sliding%20doors.step) | 35/210 | 15 | 35/35 | 通过 | 19.6 |
| 仪器传感 | [STA-901A GNSS 天线](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Electronics%20Parts/Antennas/Antenna-GNSS-STA-901A.step) | 1/179 | 3 | — | 通过 | 29.4 |
| 仪器传感 | [MB1010 测距仪](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Sensors/Ultrasonic%20Sensors/MaxSonar/MB1010/MaxSonar-MB1010.step) | 1/14 | 4 | — | 通过 | 13.2 |
| 农业水利 | [脚踏水泵整机](https://github.com/Teog-DesignTeam/Locally-made-Pedal-Driven-Pump/blob/a1470bc6370dc8790fa9ce6f08d16ddde9f423de/Pump%20%28Bicycle%20Pump%29%20.step) | 355/4963 | 24 | 22/355 | 部分件号覆盖 | 162.0 |
| 机械装配 | [Pinbot 机械底盘](https://github.com/Pinbot-factory/pinbot-mechanical/blob/cf7d60f32d797ec3000f145864ad165eadb6aadf/chassis/260627-Pinbot-chassis-180-assembly.step) | 47/1296 | 25 | 47/47 | 通过 | 76.5 |
| 机械装配 | [Pinbot 托架装配](https://github.com/Pinbot-factory/pinbot-mechanical/blob/cf7d60f32d797ec3000f145864ad165eadb6aadf/cradle/260627-Pinbot-cradle-180-blank-assembly.step) | 22/2150 | 18 | 22/22 | 输入BRep无效 | 39.7 |
| 制造设备 | [3D 打印机热端](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Hotend/hotend-3d-printer.step) | 1/129 | 14 | — | 通过 | 13.3 |
| 工业管道 | [PVC 32 三通](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Pipes%20and%20tubes/PVC%20Tee%2032mm.step) | 1/25 | 13 | — | 通过 | 19.2 |
| 电气电子 | [带灯 RJ45 接头](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Electronics%20Parts/Connectors/Ethernet-connectors/rj45-ethernet-PCB-with-leds.step) | 1/75 | 4 | — | 通过 | 9.7 |
| 电气电子 | [Schneider 微型断路器](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Breakers/Schneider_EZ9F16110_MCB/Schneider_EZ9F16110_MCB.step) | 5/104 | 11 | 5/5 | 通过 | 10.5 |
| 建筑设施 | [楼板可调脚手架](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Architectural%20Parts/Building%20Construction/Slab%20adjustable%20scaffolder.step) | 1/31 | 24 | — | 通过 | 21.1 |
| 机械传动 | [ISO 606 链轮](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Mechanical%20Parts/Chains/Sprocket/ISO%20606/Simplex%205x2%2C5/Sprocket%20ISO606%20simplex%205x2%2C5%20z18.step) | 1/133 | 9 | — | 通过 | 21.4 |
| 电气电子 | [开关电源](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Electrical%20Parts/Power%20Supplies/Switching%20power%20supply/Switching%20power%20supply.step) | 9/1573 | 16 | 9/9 | 输入BRep无效 | 64.2 |
| 工业管道 | [500 L 储水罐](https://github.com/FreeCAD/FreeCAD-library/blob/398e28462638aa1ce4d234d187b169a271d557bf/Pipes%20and%20tubes/Water%20tank%20500L.step) | 1/13 | 11 | — | 通过 | 17.0 |

### 仍存在的限制

- Pinbot 托架和开关电源输入 BRep 无效，虽然生成了 DXF 且本组布局/投影诊断通过，仍只列为参考，不计组合通过。
- 脚踏水泵只生成总览，BOM 全保留但件号覆盖不完整。需要自动拆分详图、完整件号覆盖和引线交叉专项校验。
- 五个旧案例定向复验：微型真空泵、光学相机、KP08 轴承座原文字冲突消除；件号保留完整（7/7、30/30、35/35）。方圆过渡的源跨度偏差约 7.073 mm 仍未解决；丝杠本次实际重新出 DXF，最大正交跨度差约 0.153 mm，仍未通过。不伪造补线或放宽阈值。
- 默认材料、按密度估算的重量、技术要求和粗糙度是模板可编辑假设，不是实际厂家材料或工程审批数据（尤其幕墙/塑料/电子装配）。

### 回归与复验

全仓 193 项测试：**191 通过，2 项失败**。两项均为旧发布脚本问题：EXE 用户手册 staging、`clean_temp_artifacts` 签名；未修改无关发行逻辑。新增原生小位移、文本包络及密集件号容量的回归。每个实际 DXF 独立读回，源诊断限仍为 max(0.0002, min(0.05, 0.1% 源跨度)) mm。详细结果及旧案例再测在验证数据中。

## 较早的独立公开数据集（37个模型）

本报告使用 37 个 SHA256 不重复的公开公制 STEP 文件，其中 28 个新增；包含泵、电机、气缸、轴承座、联轴器、齿带轮、机械加工件、工业风管、传感器和大型工作台装配。不是程序自造的简单块。公制声明、确切来源、许可、贡献者出处和哈希见 [来源清单](validation_sources.json)；逐实例实际结果和独立读取明细见 [验证数据](validation_results.json)。原始 STEP 和 DXF 文件不随仓库分发。

### 最终结果

- **35/37 生成实际 DXF；新增 26/28。** 工业 Racor 和 Mekanika 23.97 MB 工作台在 180 秒有限预算内未完成，不计成功。
- 35 个写出的 DXF 结构审计均为 0 错误。240 个原生线性尺寸使用真实 DXF 定义端点重测，全部与计划定义点一致，最大记录误差 2.85×10⁻¹³ mm，显示标签全部处在其数值舍入范围内。
- 35 个图实际抽检：文字压轮廓 1 个（光学相机）；文字重叠 2 对（微型真空泵、KP08 轴承座）；轮廓/文字穿图框或表格线 0，越框 0。32/35 图在这组检测中为零冲突。可见/隐藏层精确重复线 0；NIST part02 和超声传感器仍各有 2 根重复 CENTER 中心标记。
- 33/35 正交跨度落在源大小相关的诊断限内。独立源 BRep、几何跨度、文字/图框诊断交集为 **28 个**；这不是制造级图纸验收。
- 针对 26 个原版和候选都生成的新增文件，在相同检测方法下文字压轮廓 6→1，文字重叠 82→2。原版部分“生成成功”实际上含空视图，因此不把原版返回码直接当作有效出图。

### 真实对比

| 零件 / 装配 | 实际前后对比 |
|---|---|
| NIST 光谱仪加工件 | [![原始STEP及前后图](images/public-validation/nist_machined_block.png)](images/public-validation/nist_machined_block.png) |
| NIST Allied-Signal part02（源BRep无效） | [![实际微尺度恢复](images/public-validation/nist_industrial_allied_part02.jpg)](images/public-validation/nist_industrial_allied_part02.jpg) |
| PTR32 气缸 | [![实际气缸](images/public-validation/pneumatic_cylinder_ptr32.jpg)](images/public-validation/pneumatic_cylinder_ptr32.jpg) |
| Hirth 齿式联轴器 | [![实际联轴器](images/public-validation/hirth_face_coupling.jpg)](images/public-validation/hirth_face_coupling.jpg) |
| 编码电机（源BRep无效） | [![原版空图与实际恢复](images/public-validation/encoder_dc_motor.jpg)](images/public-validation/encoder_dc_motor.jpg) |
| HVAC 矩圆弯头 | [![实际风管](images/public-validation/transverse_duct_bend.jpg)](images/public-validation/transverse_duct_bend.jpg) |

图片来自真实 CLI 计算后的图纸预览，所有候选 DXF 都另行读取核验；NIST 源图是独立 OpenCASCADE 剖分渲染。截图中的模板材质、质量、技术要求、粗糙度等为可编辑模板内容，不代表原厂家认证。

### 几何及标注改进

- 准确处理截断圆弧范围和真实半径箭头，抑制没有来源证据的螺纹/深度/均布/倒角定义。
- 主模型使用精确分析包围盒；若所有实际可见几何恢复失败则返回明确错误，不再生成 100×100mm 假空视图。微尺寸适配真实弦差、边长、中心线及 20:1 / 50:1 / 100:1 / 200:1 合理放大；真实模型不缩放。R2010 与 R12 保存后实际文字高度回读一致，避免固定 0.2mm 模型字号令微型标注放大。
- 真正按同层、相同序列化端点去除可见/隐藏重复线；保留不同可见性。整图多视图避让和统一多列 BOM 布局保留原始标注定义点。
- Poly 投影为空时尝试实际 Exact HLR。严格 EXACT 设置下，仅低复杂度主模型的真实 Poly 跨度偏差显著时作 Exact 重试，实际恢复轮廓跨度改善才采用。

### 关键未验收情况

NIST 加工件真实精确范围 6.22665×4.12498×4.23832mm，旧候选主视图偏差 0.071/0.035mm，最终记录精度下三个正交跨度一致。NIST part02 源声明 mm、精确范围约 0.282×0.117×0.052mm；旧版 LEFT 伪造空图，候选恢复后使用 200:1 放大和真实总体尺寸，源本身无效，仅参考。编码电机源本身无效（13实体/241面），旧版四视图均为空却返回成功；真实 Exact 回退恢复 23.2×19×65mm 主/俯/左跨度，但多体装配默认关闭隐藏线，不算完整制造图。

HVAC 半径过渡误差 0.118→0.010mm，矩圆弯头 0.270→0.004mm。方圆过渡 FRONT/TOP 仍差 7.073mm；螺纹丝杠 FRONT/TOP/LEFT 仍差约 0.124/0.041/0.153mm，两件明确未通过几何跨度诊断。没有填充假轮廓。大型工作台源读回也超时，无法确认拓扑；保留失败，不缩减成简单替代模型。

### 逐例结果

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

### 验证方法及复现

独立使用 OCP STEPControl_Reader + BRepBndLib.AddOptimal_s 读取源边界，并检查 BRep 拓扑；再使用 ezdxf 真实读取写出的 DXF，按 LINE/ARC/CIRCLE 真实几何分配正交视图、计算源尺寸差；使用真实文字矩形、Shapely 采样轮廓和表/框实际边线检查重叠。诊断限为 max(0.0002, min(0.05, 0.1% 源跨度)) mm，仅用于检测明显异常，不是公差或认证。文字近边擦过容差 0.25 纸面mm、两字框交面积超过较小字框 15% 记重叠，实际 CAD 字体与轮廓可略异。

安装仓库要求的 OpenCASCADE Python 绑定及 ezdxf/Shapely 后，按清单链接下载经哈希校验的源文件，独立目录中运行：

```bash
python main.py convert source.step -o result.dxf --mode assembly_only --no-cache --json --json-out result.json --preview result.png
```

全部真实数据使用相同模型单位 mm，按实际 CLI 进行有限并发与超时控制。每例的实际阶段耗时仅为观测数据，不是公平隔离性能基准，不宣称全面提速；35图结构审计也不是 GD&T、隐藏线全语义或制造批准。

全仓测试首次 190 项：185 通过、5 失败。公开原版复验相同五项时法兰端盖旧硬编码标签断言及两个发布脚本失败可复现；冻结后修正过期缓存key断言、合法均布标签期望、空虚拟HLR的明确拒绝语义和新的几何/导出回归，定向 13/13 通过。两个旧发行包装失败未改。未把未完整重跑的整套宣称为 188/190 通过。

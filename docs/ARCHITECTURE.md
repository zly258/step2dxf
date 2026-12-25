# step2dxf 系统架构与标准目录规范

## 1. 标准目录结构 (`src/` 源码架构)

```text
step2dxf/
├── src/                        # 核心源代码包 (All Python source packages)
│   ├── core/                   # 领域模型、配置管理、工作区、多标准注册表、字体解析与全局异常弹窗
│   │   ├── models.py           # 3D 实体、投影图元、标注计划与转换结果数据结构
│   │   ├── config_manager.py   # JSON 持久化配置 (config/drawing_config.json，GUI 与 CLI 共享)
│   │   ├── project_workspace.py# 按模型独立构建的工程工作区 (projects/<model_stem>/)
│   │   ├── standards_registry.py # GB/T、ISO、ASME、DIN 四大制图标准注册表
│   │   ├── font_resolver.py    # 跨平台中文字体自动匹配与 STEP 编码解析
│   │   ├── i18n.py             # 中英双语词典
│   │   ├── logger.py           # 滚动日志管理 (logs/app_YYYY-MM-DD.log, convert_*.log, error_*.log)
│   │   └── error_handler.py    # @safe_gui_slot 异常装饰器与全局异常弹窗拦截
│   ├── engine/                 # 三维几何解析、消隐投影、剖切与主流水线
│   │   ├── step_reader.py      # AP203/AP214 STEP 解析、BOM 合并与包围盒提取
│   │   ├── occ_bridge.py       # OpenCASCADE HLRBRep_Algo 精确三维消隐与多面回退引擎
│   │   ├── hlr_projector.py    # 多视图投影、同轴圆弧缝合与双层 HLR 磁盘缓存
│   │   ├── section_slicer.py   # A-A 真实三维平面剖切与 4 种工业剖面线填充
│   │   ├── feature_extractor.py# 孔系、圆弧、阶梯定位与装配特征自动识别
│   │   ├── step_generator.py   # 内置 7 个典型工业 STEP 模型生成器
│   │   └── pipeline_runner.py  # 图框预览、单件/装配多图拆解、按需单零件出图总控流水线
│   ├── dxf/                    # 二维视图排布、三层防重叠自动标注、图框块属性与导出
│   │   ├── template_manager.py # GB A0–A4 图框模板生成与 BLOCK/ATTDEF/INSERT 动态解析
│   │   ├── symbol_manager.py   # 独立 DXF 工程符号块模板 (templates/symbols/SYM_*.dxf)
│   │   ├── view_layout.py      # 第一角/第三角正交视图排布与 85% 空间利用率自动比例
│   │   ├── auto_dimension.py   # 最多 3 层线性尺寸轨分配、径向短引线避让与轴测图专属件号
│   │   ├── title_bom_block.py  # 标题栏、会签栏、修改栏与 8 列自适应字宽 BOM 明细表
│   │   ├── layer_dxf_writer.py # AutoCAD R2010 原生图层与关联标注写入器
│   │   ├── vector_renderer.py  # 高分辨率 PNG 预览渲染器
│   │   └── pdf_exporter.py     # 彩色审图版与黑白打印版双模式矢量 PDF 导出器
│   ├── gui/                    # 原生 PySide6 桌面交互工作台
│   │   ├── pyside_app.py       # 主窗口（285px 紧凑侧边栏、正交对齐拖拽画布、内置案例切换）
│   │   └── frame_dialog.py     # 5 大对话框（图框与块属性、标注与符号 10 项矢量图例、图层、BOM、批量出图）
│   └── cli/                    # 命令行接口
│       └── runner_cli.py       # convert / batch / inspect / templates / schema 命令
├── config/
│   └── drawing_config.json     # 全局默认配置文件（GUI 与 CLI 共享）
├── logs/                       # 运行日志 (logs/app_YYYY-MM-DD.log, error_YYYY-MM-DD.log, ...)
├── projects/                   # 项目工作区与内置模型库
│   └── samples/                # 7 个内置典型工业 STEP 模型案例
├── templates/                  # 标准 CAD 模板资源库
│   ├── frames/                 # GB_A0_Horizontal.dxf ~ GB_A4_Horizontal.dxf
│   └── symbols/                # SYM_*.dxf 标准工程符号块模板
├── tests/                      # 30 项全覆盖单元与集成测试套件
├── docs/                       # 项目文档
└── scripts/                    # 自动化构建与发布打包脚本
```
